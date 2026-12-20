"""Verify the private Chat lease and application migration. No model or SDK."""
from copy import deepcopy
import gzip
from hashlib import sha256
import json
from pathlib import Path
import re
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT))
from tools.evalscope.nvml_process_query import verify_lease_samples

ISSUE = HERE.parent/'serve-combined-delivery-20261217'
PACK = HERE.parent/'serve-implicit-targets-20261220/readback.json'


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
    assert r['program'] == digest(ROOT/'tools/examples/response_project_receipt.py')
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
    (first, read, answer), (lookup, cut), (again, resumed), (local,) = [a['rows'] for a in actions]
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
    assert ids[0] != ids[1]
    assert proof == dict(source, completion_id=ids[1], call_id='call_' + ids[0] + '_0')
    for line in (tool, final):
        assert ' released=1 ' in line and ' outcome=success ' in line and ' reason=completed ' in line
    stats = r['observations']
    assert [s['label'] for s in stats] == ['start', 'drop', 'commit', 'resume', 'local']
    for i, s in enumerate(stats):
        assert not any(s['beta'].values())
        assert (s['prompt'], s['generated']) == ((496, 36) if i else (0, 0))
        assert s['alpha'] == dict(admitted=2 if i else 0, tokens=s['prompt']+s['generated'], reserved=0)


def migrations():
    records = load(HERE/'migration.json')
    assert [r['name'] for r in records] == ['v1', 'before', 'current']
    assert [r['sha256'] for r in records] == [
        'c5224396c3cf074db82fd6a60a53f675dc5960f34a2459eb758516bed8ad6182',
        '4734c7f9c28008222bbbe80f791188e43a2fdab08ce415513351b877ff59ec44',
        digest(ROOT/'tools/examples/response_project_receipt.py')]
    for i, record in enumerate(records, 1):
        a, b, final, typed, wrong = record['rows']
        assert [row['case'] for row in record['rows']] == ['tool-first', 'answer-first', 'final', 'typed', 'quality']
        for row in record['rows']:
            assert row['version'] == f'chat-release-v{i}' and row['reads'] == 1 and row['retained']
            assert row['final'] == (i != 3 or row is not wrong)
            assert row['history'] == (i == 3 or row in (a, b))
        assert a['states'] == b['states'] == ['ConnectionResetError', 792, 792]
        assert a['calls'] == ['tool-first', 'tool-lookup', 'answer-first']
        assert b['calls'] == wrong['calls'] == ['tool-first', 'answer-first', 'answer-lookup']
        assert final['states'] == [792, 792, 792]
        assert final['calls'] == typed['calls'] == ['tool-first', 'answer-first']
        assert typed['states'] == [792, 'ValueError' if i == 3 else 792.0, 'ValueError']
        assert i == 3 or type(typed['states'][1]) is float
        assert wrong['states'] == ['ValueError', 'UnresolvedRead' if i == 3 else 792]
    log = (HERE/'tests.log').read_text()
    assert log.count(' ... ok\n') == 52 and re.search(r'Ran 52 tests in .*\n\nOK\s*$', log)


if __name__ == '__main__':
    data = json.loads(gzip.decompress((HERE/'observation.json.gz').read_bytes()))
    check(data)
    migrations()
    for path, value in [
        (('result', 'history'), '0'*64),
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
    print('Chat proof: rev794, one read, two generations, two lookups, local reopen, 15 migrations, 52 tests')
