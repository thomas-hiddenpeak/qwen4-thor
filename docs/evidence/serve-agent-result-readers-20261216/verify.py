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
old = json.loads((HERE.parent / 'serve-hosted-output-readers-20261216/readback.json').read_bytes())
assert pack['previous_archive_sha256'] == old['final_archive_sha256']
assert pack['final_archive_sha256'] == 'ad4b6a90f0ccb36d9b0bfe194735ef53d445502dba734901131e5e488ceb0ebb'
assert len(FILES) == 8 and pack['files'] == {
    path: hashlib.sha256((ROOT / path).read_bytes()).hexdigest() for path in FILES}
assert [path for path in FILES if pack['files'][path] != old['files'][path]] == pack['changed'] == [
    'tools/serve_responses/stream_client.mjs', 'tools/serve_responses/stream_client.py']
observations = json.loads(gzip.decompress((HERE / 'observations.json.gz').read_bytes()))
assert observations['base'] == '6662d2f76a09e9c2a82645866e1d4e489f0069c3'
logs = observations['logs']
assert 'Ran 189 tests' in logs['py'] and logs['py'].strip().endswith('OK')
assert '# pass 180\n# fail 0\n# cancelled 0\n# skipped 0\n# todo 0\n' in logs['mjs']
rows = cases()
assert len(rows) == 57 and sum(r['valid'] for r in rows.values()) == 12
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
            accepted = row['valid'] if mode == 'new' else key != 'policy-none'
            assert decision and (decision == 'accepted') == accepted, (sdk, key)
            assert calls == (['POST'] if row['get'] is None else ['GET']) * (1 + row['fallback'])
            if row['events'] is None:
                assert sequence is None and terminal is False
            elif row['fallback'] or not accepted:
                assert sequence == 1 and terminal is False
            else:
                assert sequence == row['events'][-1]['sequence_number'] and terminal is True
        methods = [method for *_, calls in results.values() for method in calls]
        assert methods.count('POST') == 0 and methods.count("GET") == 66

for source, count in [('serve-hosted-output-readers-20261216', 786), ('serve-file-search-receipts-20261216', 300)]:
    prior = json.loads(gzip.decompress((HERE.parent / source / 'observations.json.gz').read_bytes()))
    assert observations['reuse'][source] == prior['runs']['new']
    assert sum(map(len, observations['reuse'][source].values())) == count

host = json.loads((HERE / 'host.json').read_bytes())
assert host['arch'] == 'aarch64' and 'Thor' in host['model']
assert host['versions'] == dict(old=old['final_archive_sha256'], new=pack['final_archive_sha256'])
saves, checks = host['saves'], {}
assert len(saves) == 8
for kind in ('agent', 'ordinary'):
    for source in host['versions']:
        label = kind + '-' + source + '-'
        digest = saves[label + 'python']
        assert digest == saves[label + 'node'] and len(bytes.fromhex(digest)) == 32
        assert (digest == saves[kind + '-old-python']) == (source == 'old' or kind == 'ordinary')
        for writer in ('python', 'node'):
            for target in host['versions']:
                for language in ('python', 'node'):
                    held = kind == 'agent' and target != source
                    key = label + '-'.join((writer, target, language))
                    checks[key] = 'held-and-read-stored' if held else 'resumed'
assert checks == host['checks'] and len(checks) == 32
print('Delegated output: 369 tests, six SDK pairs, 72 valid reads, 270 rejected, 264 new rejections')
print('Thor checkpoints: 24 resumed, 8 held with separate stored read. Previous 1086 decisions unchanged.')
