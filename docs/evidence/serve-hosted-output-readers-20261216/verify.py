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
from execution_cases import cases as execution_cases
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
old = json.loads((HERE.parent / 'serve-file-search-receipts-20261216/readback.json').read_bytes())
assert pack['previous_archive_sha256'] == old['final_archive_sha256']
assert pack['final_archive_sha256'] == '5b014f4c930e726e876291b87055827db9ad0d0ca2a49eef0b3d8b9adbe67209'
assert len(FILES) == 8 and pack['files'] == {
    path: hashlib.sha256((ROOT / path).read_bytes()).hexdigest() for path in FILES}
assert [path for path in FILES if pack['files'][path] != old['files'][path]] == pack['changed'] == [
    'tools/serve_responses/stream_client.mjs', 'tools/serve_responses/stream_client.py']
observations = json.loads(gzip.decompress((HERE / 'observations.json.gz').read_bytes()))
assert observations['base'] == 'dfe7df5b4d46cd58eeafdb6e7c450dc246fbee6b'
logs = observations['logs']
assert len(observations['early']) == 4 and 'FAILED (errors=1)' in logs['first-meta.py']
assert 'Ran 185 tests' in logs['check-combined.py'] and logs['check-combined.py'].strip().endswith('OK')
assert '# pass 176\n# fail 0\n# cancelled 0\n# skipped 0\n# todo 0\n' in logs['check-combined.mjs']
rows = cases() | execution_cases()
assert len(rows) == 131 and sum(r['valid'] for r in rows.values()) == 50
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
            accepted = row['valid'] if mode == 'new' else True
            assert decision and (decision == 'accepted') == accepted, (sdk, key)
            early = mode == "new" and key in ("shell-lookup-index", "shell-lookup-identity")
            assert calls == (['POST'] if row['get'] is None else ['GET']) * (1 + (row['fallback'] and not early))
            if row['events'] is None:
                assert sequence is None and terminal is False
            elif row['fallback'] or not accepted:
                assert sequence == 1 and terminal is False
            else:
                assert sequence == row['events'][-1]['sequence_number'] and terminal is True
        methods = [method for *_, calls in results.values() for method in calls]
        assert methods.count('POST') == 12 and methods.count("GET") == (139 if mode == "old" else 137)

previous = HERE.parent / 'serve-file-search-receipts-20261216'
file_runs = json.loads(gzip.decompress((previous / 'observations.json.gz').read_bytes()))
assert observations['files'] == file_runs['runs']['new']
assert set(observations['files']) == set(runs['new'])
assert all(len(records) == 50 for records in observations['files'].values())
print("Hosted outputs: 361 tests, six SDK pairs, 300 valid reads, 486 new rejections, 300 unchanged file reads")
