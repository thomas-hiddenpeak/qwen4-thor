"""Verify input recovery, query traces, pinned sources and selected test logs offline."""
import gzip
from hashlib import sha256
import json
from pathlib import Path
import re
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(HERE))
from cases import cases


def read(name):
    data = (HERE/name).read_bytes()
    return json.loads(gzip.decompress(data) if name.endswith('.gz') else data)


def identities():
    prev = read('../serve-chat-history-guard-20261217/readback.json')
    cur = read('readback.json')
    assert cur['previous_archive_sha256'] == prev['final_archive_sha256'] != cur['final_archive_sha256']
    assert prev['files'].keys() == cur['files'].keys() and len(cur['files']) == 8
    changed = {k for k,v in cur['files'].items() if prev['files'][k] != v}
    assert changed == set(cur['changed']) == {
        'tools/examples/chat_client.py', 'tools/examples/js/chat_client.mjs'}
    assert all(sha256((ROOT/k).read_bytes()).hexdigest() == v for k,v in cur['files'].items())
    checks = read('checks.json.gz')
    assert set(checks['updated_semantics']) == changed
    semantics = json.loads((ROOT/'docs/serve-input-semantics-v1.json').read_bytes())
    for key in changed:
        assert semantics['sources_sha256'][key] == cur['files'][key]
        semantics['sources_sha256'][key] = prev['files'][key]
    raw = (json.dumps(semantics,ensure_ascii=False,indent=2)+'\n').encode()
    assert sha256(raw).hexdigest() == checks['prior_semantics_sha256']
    assert checks['prior_semantics_sha256'] == read(
        '../serve-chat-history-guard-20261217/change-validation.json')['inputs']['docs/serve-input-semantics-v1.json']
    assert 'generated contract drift:' in checks['logs']['check----check-semantics.log']
    assert checks['semantics_check'] == dict(command=['python3','-IB','tools/serve_protocol/build_contract.py',
                                                    '--check-semantics'],exit=0,output='')
    assert checks['commands'][-1] == checks['semantics_check']['command']
    logs = checks['logs']
    assert len(checks['commands']) == len(logs) == 8
    total = 0
    for cmd in checks['commands'][:-1]:
        path = Path(cmd[-1])
        log = logs[f'check-{path.parent.name}-{path.name}.log']
        if path.suffix == '.py':
            assert log.rstrip().endswith('OK')
            total += int(re.search(r'^Ran (\d+) tests ',log,re.M)[1])
        else:
            assert path.suffix == '.mjs' and '# pass 135' in log
            assert all('# '+s+' 0' in log for s in ('skipped','fail','cancelled','todo'))
            total += 135
    assert total == 338


def replay():
    results = read('results.json.gz')
    plans = cases()
    assert len(plans) == 18 and sum(case['outcome'] == 'ok' for case in plans.values()) == 7
    assert plans['a']['answer'] == '42' and plans['b']['answer'] == '43'
    assert json.loads(plans['tool-dialogue']['answer']) == {'revision':762}
    assert plans['a']['request'] == plans['same-id-different-input']['request']
    assert plans['b']['wire'] == plans['same-id-different-input']['wire']
    assert plans['b']['id'] == plans['a']['id']
    assert plans['a']['tag'] != plans['b']['tag']
    for phase in ('before','after'):
        assert set(results[phase]) == {'python','node-6.34.0','node-7.47.0'}
        for reader, records in results[phase].items():
            assert records.keys() == plans.keys()
            for name,case in plans.items():
                query = [['limit',str(case['size'])],['order','asc'],['q4t_history_id',case['tag']]]
                cursor = json.loads(case['wire'][1])['last_id']
                calls = [[], query, [['after',cursor],*query]]
                outcome = 'ok'
                if phase == 'after' and case['outcome'] == 'mismatch':
                    assert case['request']['messages'] != case['original']
                    outcome = ('incomplete stored Chat history' if name == 'missing-last-message'
                               else 'stored Chat input mismatch')
                assert records[name] == dict(calls=calls,outcome=outcome), (reader, name)
            assert sum(len(record['calls']) for record in records.values()) == 54


if __name__ == '__main__':
    if not __debug__:
        raise SystemExit('Verification requires a normal interpreter')
    identities()
    replay()
    print('338 targeted tests, 54 paired cases, 21 retained and 33 mismatches rejected')
