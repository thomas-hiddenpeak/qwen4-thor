"""Verify a typed Chat project query, the private lease and plain directory compatibility. No model or SDK."""
from copy import deepcopy
from decimal import Decimal
import gzip
from hashlib import sha256
import json
from pathlib import Path
import re
import runpy
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT))
from tools.evalscope.nvml_process_query import verify_lease_samples

ISSUE = HERE.parent/'serve-combined-delivery-20261217'
PACK = HERE.parent/'serve-response-tools-echo-20261220/readback.json'


def load(path):
    return json.loads(path.read_bytes())


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def check(result):
    r = result['result']
    pins = load(PACK)
    for name, expected in pins['files'].items():
        assert digest(ROOT/name) == expected
    assert len(pins['files']) == 8 and r['reader'] == pins['files']['tools/serve_responses/stream_client.py']
    # Reconstruct the actual application that ran on Thor from the local
    # changes made after independent review. No Git history is needed.
    edits = load(HERE/'review.json')
    assert edits['live_commit'] == 'f278f574c7666f236380b2bdbe014b3e53f87e97'
    path = ROOT/'tools/examples/response_project_receipt.py'
    assert digest(path) == edits['checked']
    lines = path.read_text().splitlines(keepends=True)
    assert [x['line'] for x in edits['edits']] == [9, 817, 820, 826, 927, 932, 940, 950, 959, 961, 973, 997]
    for change in reversed(edits['edits']):
        start = change['line']-1
        end = start+len(change['added'])
        assert lines[start:end] == change['added']
        lines[start:end] = change['original']
    assert sha256(''.join(lines).encode()).hexdigest() == r['program'] == edits['live']
    registered = load(ISSUE/'issued.json')['publication']
    package = load(ISSUE/'registration/packages.json')['primary']
    assert r['revision'] == registered['publication_revision'] == 794
    assert r['manifest'] == registered['primary'] == package['manifest_sha256']
    assert r['engine'] == registered['engine'] == package['binary'] and r['ingress'] == package['ingress_sha256']
    assert r['protected'] == registered['protected_files'] == 13 and r['unchanged'] and r['ports_free']
    assert r['status'] == 'OBSERVED' and r['exit'] == 0 and r['starts'] == len(r['gateways']) == 1
    lease = load(HERE/'lease.json')
    assert lease['lease_inherited_by_child'] and lease['compute_backend'] == 'nvml'
    verify_lease_samples(lease, result['queries'])
    assert {tuple(q['pids']) for q in result['queries']} == {(), (r['pid'],)}
    events = result['events']
    assert events[0]['event'] == 'lease_acquired' and events[-1]['event'] == 'lease_released'
    assert events[-1]['status'] == 'COMPLETED' and 0 < events[-1]['monotonic'] - events[0]['monotonic'] < 360
    samples = [e for e in events if e['event'] in ('preflight', 'monitor')]
    assert len(samples) > 1 and all(not e['conflicts'] and not e['unreadable_processes'] for e in samples)
    ledger = result['ledger']
    assert ledger['enabled'] and ledger['event'] == 'server_destroyed' and not any(ledger[k] for k in (
        'poisoned', 'entries', 'charged_bytes', 'live_bytes', 'pending_bytes', 'unknown_bytes',
        'backend_failures', 'contract_failures'))
    assert r['version'] == 'chat-release-v3'
    assert r['receipt']['lookup_field'] == 'q4t_replay_only' and r['receipt']['lookup_value'] is True
    assert r['receipt']['requires_store'] and r['receipt']['header'] == 'Idempotency-Key'
    actions = r['actions']
    assert len({a['pid'] for a in actions}) == 4
    assert [a['name'] for a in actions] == ['drop', 'commit', 'resume', 'local']
    assert [a['code'] for a in actions] == [74, 74, 0, 0]
    (first, read, answer), (lookup, decoded, cut), (again, repeated, resumed), (local,) = [
        a['rows'] for a in actions]
    assert first['format'] is None
    schema = dict(type='object', required=['publication_revision'],
                  properties={'publication_revision': {'type': 'integer'}}, additionalProperties=False)
    assert answer['format'] == dict(type='json_schema', json_schema=dict(
        name='release', strict=True, schema=schema))
    assert repeated == decoded and decoded['finish'] == 'stop'
    assert json.loads(decoded['content'], parse_float=Decimal, object_pairs_hook=list) == [
        ('publication_revision', 794)]
    assert (first['request'], answer['request']) == ('tool', 'answer')
    assert first['lookup'] is answer['lookup'] is False and first['http'] == answer['http'] == 200
    for field in ('key', 'body'):
        assert first[field] != answer[field]
        assert all(re.fullmatch('[0-9a-f]{64}', a[field]) for a in (first, answer))
    assert lookup == again == dict(answer, lookup=True)
    assert r['history'] == cut['before_final'] == r['final']['history']
    assert re.fullmatch('[0-9a-f]{64}', r['history'])
    proof = resumed['proof']
    assert local == resumed and r['final']['answer'] == proof
    source = dict(publication_revision=794, sha256=digest(ISSUE/'issued.json'),
                  citation='[docs/evidence/serve-combined-delivery-20261217/issued.json:L4-L6]')
    assert read == dict(read=source)
    tool, final = result['ends']
    ids = [re.search(r' id=(chatcmpl-auto-[a-f0-9]{32}) event=end ', line)[1] for line in (tool, final)]
    assert ids[0] != ids[1] == decoded['response']
    assert proof == dict(source, completion_id=ids[1], call_id='call_' + ids[0] + '_0')
    for line in (tool, final):
        assert ' released=1 ' in line and ' outcome=success ' in line and ' reason=completed ' in line
    stats = r['observations']
    assert [s['label'] for s in stats] == ['start', 'drop', 'commit', 'resume', 'local']
    for i, s in enumerate(stats):
        assert not any(s['beta'].values())
        assert (s['prompt'], s['generated']) == ((657, 42) if i else (0, 0))
        assert s['alpha'] == dict(admitted=2 if i else 0, tokens=s['prompt']+s['generated'], reserved=0)


def migrations():
    records = load(HERE/'migration.json')
    prior = load(HERE.parent/'serve-chat-answer-proof-20261220/migration.json')
    assert [r['name'] for r in records] == ['v1', 'before', 'current', 'main-v3']
    assert records[:2] == prior[:2]
    assert records[2]['sha256'] == digest(ROOT/'tools/examples/response_project_receipt.py')
    assert records[3]['sha256'] == '0648702dbef0d6b99c74c2aebeab3f7f8838284a28a126c9da4115da0b44175a'
    assert records[2]['rows'] == records[3]['rows'] == prior[2]['rows']
    for entry in records:
        assert len(entry['rows']) == 5
        assert all(row['reads'] == 1 and row['retained'] for row in entry['rows'])
    log = (HERE/'tests.log').read_text()
    assert log.count(' ... ok\n') == 82 and re.search(r'Ran 82 tests in .*\n\nOK\s*$', log)
    assert sum(line.startswith('test_structured_chat_') for line in log.splitlines()) == 5


if __name__ == '__main__':
    data = json.loads(gzip.decompress((HERE/'observation.json.gz').read_bytes()))
    check(data)
    migrations()
    runpy.run_path(str(HERE/'replay.py'), run_name='__main__')
    for path, value in [
        (('result', 'history'), '0'*64),
        (('result', 'actions', 0, 'rows', 2, 'format', 'json_schema', 'strict'), False),
        (('result', 'actions', 1, 'rows', 1, 'content'), '{"publication_revision":793}'),
        (('result', 'actions', 2, 'rows', 1, 'response'), 'other'),
        (('result', 'actions', 1, 'rows', 0, 'lookup'), False),
        (('result', 'actions', 2, 'rows', 0, 'key'), 'f'*64),
        (('result', 'actions', 3, 'rows', 0, 'proof', 'publication_revision'), 793),
        (('result', 'observations', 3, 'alpha', 'admitted'), 3),
        (('result', 'unchanged'), False), (('ledger', 'entries'), 1),
    ]:
        other = deepcopy(data)
        node = other
        for key in path[:-1]:
            node = node[key]
        node[path[-1]] = value
        try:
            check(other)
        except AssertionError:
            continue
        raise AssertionError(path)
    print('Structured Chat rev794, one read, two generations, two lookups, local reopen, 20 migrations, 82 tests')
