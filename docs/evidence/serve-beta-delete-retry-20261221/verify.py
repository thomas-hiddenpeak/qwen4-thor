"""Replay the native observations without credentials, HTTP or a model."""
import csv
import gzip
from hashlib import sha256
import io
import json
from pathlib import Path
import sys


HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT))
from tools.serve_audit import sdk_recovery_matrix as sdk, single_attempt_guide as guide
from tools.serve_audit import stored_write_matrix as matrix


def read(name, folder=HERE):
    body = (folder/name).read_bytes()
    return json.loads(gzip.decompress(body) if name.endswith('.gz') else body)


def check_run(folder, pub, native, ingress, *, failed=False):
    lease = read('lease.json', folder)
    result = read('observation.json.gz', folder)
    state = 'COMMAND_FAILED' if failed else 'COMPLETED'
    assert lease['status'] == state and lease['child_returncode'] == int(failed)
    assert lease['compute_backend'] == 'nvml' and lease['lease_inherited_by_child']
    assert not lease['external_lease'] and not lease['performance_acceptance']
    events, queries = result['events'], result['queries']
    assert events[0]['event'] == 'lease_acquired' and events[-1]['event'] == 'lease_released'
    assert events[-1]['status'] == state and 0 < events[-1]['monotonic'] - events[0]['monotonic'] < 600
    assert not any(e.get('conflicts') or e.get('unreadable_processes') for e in events)
    nvml = lease['nvml_session']
    assert nvml['status'] == 'OK' and nvml['worker_reaped'] and nvml['worker_returncode'] == 0
    assert len(queries) == nvml['queries'] == nvml['completed_queries'] > 0
    assert all(q['status'] == 'OK' and q['pids'] in ([], [result['pid']]) for q in queries)
    assert any(q['pids'] == [result['pid']] for q in queries)
    assert result['status'] == ('INCOMPLETE' if failed else 'PASS')
    assert result['engine'] == native['engine'] and result['protocol'] == native['protocol']
    assert result['ingress'] == ingress['binary']
    assert result['registered_engine'] == pub['engine'] != result['engine']
    assert result['manifest'] == pub['primary'] and result['registered_revision'] == 794
    assert result['protected_unchanged'] and len(result['protected']) == pub['protected_files'] == 13
    assert result['starts'] == 1 and result['model_exit'] == 0 and result['ports_free']
    assert result['cleanup'] == dict(removed=['client-policy.json', 'tls/key.pem', 'ingress/ingress.json'],
                                     model_gone=True)
    trace = result['trace']
    assert sum('released=1 outcome=success' in line for line in trace) == (1 if failed else 3)
    assert trace[-2].endswith('shutdown complete (0 in-flight remaining)')
    quota = json.loads(trace[-1].split('] ', 1)[1])
    assert quota['event'] == 'server_destroyed' and quota['enabled'] and not quota['poisoned']
    assert all(quota[k] == 0 for k in ('charged_bytes', 'live_bytes', 'pending_bytes', 'unknown_bytes'))
    return result


def check_device():
    thor = read('thor.json')
    pub = read('../serve-combined-delivery-20261217/issued.json')['publication']
    assert thor['arch'] == 'aarch64' and 'Thor' in thor['model']
    assert thor['registered_state'] == pub['desired'] == 'STOPPED' and pub['publication_revision'] == 794
    stage = 'serve-public-search-callers-20261221'
    native = matrix.bound_record(HERE.parent, stage, 'final-native.json.gz')
    ingress = matrix.bound_record(HERE.parent, 'serve-chatkit-session-cache-20261220', 'ingress.json.gz')
    src = gzip.decompress((HERE.parent/stage/'final-sources.json.gz').read_bytes())
    assert sha256(src).hexdigest() == native['source_manifest']
    manifest = json.loads(src)
    assert len(manifest) == native['sources']
    for obj in ingress['objects'].values():
        for path, digest in obj['inputs'].items():
            assert sha256((ROOT/path).read_bytes()).hexdigest() == digest
    for path in ('src/server/chat_http.cpp', 'src/server/responses_api.cpp',
                 'src/server/http_request.cpp', 'include/q4t/server/application_routes.h'):
        assert sha256((ROOT/path).read_bytes()).hexdigest() == manifest[path]
    first = check_run(HERE/'first', pub, native, ingress, failed=True)
    assert len(first['partial']) == 5 and 'AssertionError' in first['driver_error']
    assert 'reproduced synchronous stream mismatch' in (HERE/'transport.txt').read_text()
    final = check_run(HERE, pub, native, ingress)
    assert first['protected'] == final['protected']
    question = ('Return only the decimal revision from this q4t release record. ' +
                json.dumps(dict(publication_revision=pub['publication_revision'], desired=pub['desired'])))
    calls = [e for e in final['business']['events'] if e.get('method') == 'POST']
    assert len(calls) == 3 and calls[-1]['input']['messages'] == [dict(role='user', content=question)]
    for index, event in enumerate(calls):
        assert 'id=' + event['body']['id'] + ' ' in final['trace'][index]
        if index < 2:
            assert event['input']['input'] == question and event['input']['store'] is True
            assert event['body']['output'][0]['content'][0]['text'].strip() == '794'


def check_tables():
    previous = HERE.parent/matrix.ITEM_READS
    detail = matrix.with_beta_delete().encode()
    assert detail == (HERE/'matrix.csv').read_bytes() and detail.startswith((previous/'matrix.csv').read_bytes())
    table = sdk.build(table=matrix.beta_delete.TABLE)
    assert table.encode() == (HERE/'sdk.csv').read_bytes()
    summary = sdk.summary(table)
    assert [summary[k] for k in ('observations', 'beta_observations', 'single_attempt_only')] == [7600, 1894, 114]
    rows = guide.build(table=matrix.beta_delete.TABLE)
    stream = io.StringIO()
    writer = csv.DictWriter(stream, fieldnames=rows[0], lineterminator='\n')
    writer.writeheader()
    writer.writerows(rows)
    assert stream.getvalue().encode() == (HERE/'guide.csv').read_bytes()
    prior = HERE.parent/matrix.UPLOAD_SESSION
    for file, old in [('sdk.csv', previous), ('guide.csv', prior)]:
        original = csv.DictReader(io.StringIO((old/file).read_text()))
        current = csv.DictReader(io.StringIO((HERE/file).read_text()))
        changes = [(a, b) for a, b in zip(original, current, strict=True) if a != b]
        assert sorted(b['sdk'] for _, b in changes) == matrix.sdk_index(HERE.parent)
        for a, b in changes:
            assert a.keys() == b.keys() and a['method'] == b['method'] == 'DELETE'
            assert a['target'] == b['target'] == matrix.beta_delete.TARGET
            assert a['single_attempt_only'] == 'yes' and b['single_attempt_only'] == ''
            assert {k for k in a if a[k] != b[k]} == {
                'single_attempt_only', 'outcomes', 'observations', 'sources', 'evidence',
                *(['operations'] if file == 'sdk.csv' else [])}
    assert len(rows) == 120 and all(r['automatic_retry'] == r['original_result_receipt'] == 'no' for r in rows)
    print('Verified 12 beta DELETE pairs, 7600 recovery rows, 114 single-send-only rows, 120 safe next steps')


if __name__ == '__main__':
    check_device()
    check_tables()
