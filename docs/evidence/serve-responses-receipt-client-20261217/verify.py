"""Check the standalone package inputs, real SDK request records and negative outcomes."""
import gzip
import json
import sys
from copy import deepcopy
from hashlib import sha256
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path[:0] = [str(HERE), str(ROOT)]
from cases import cases
from tools.ci.client_handoff import FILES


def read(name):
    p = HERE/name
    data = p.read_bytes()
    return json.loads(gzip.decompress(data) if name.endswith('.gz') else data)


def verify(rows):
    assert set(rows) == {'python-2.8.1', 'python-2.33.0', 'python-3.42.1', 'python-3.55.1',
                         'node-6.34.0', 'node-7.47.0'}
    expected = cases()
    assert len(expected['rows']) == 14
    assert sum(len(v) for v in rows.values()) == 140
    for sdk, actual in rows.items():
        modes = [False, True] if sdk.startswith('python') else [True]
        assert actual == [dict(asynchronous=mode, name=row['name'], outcome=row['outcome'],
                               requests=[['POST','0','/v1/responses']])
                          for mode in modes for row in expected['rows']]


def main():
    assert __debug__
    meta = read('readback.json')
    prior = read('../serve-chat-answer-lookup-20261216/readback.json')
    assert meta['previous_archive_sha256'] == prior['final_archive_sha256']
    assert meta['files'] == {p:sha256((ROOT/p).read_bytes()).hexdigest() for p in FILES}
    assert meta['changed'] == [p for p in FILES if meta['files'][p]!=prior['files'][p]] == list(FILES[5:])
    assert meta['final_archive_sha256'] != meta['previous_archive_sha256']
    checks = read('checks.json.gz')
    for name, count, rejected in [('observation.json.gz',41,0), ('native',23,0),
                                  ('business-01',50,14), ('work',51,44)]:
        audit = checks['audits'][name+'-wire-review.json']
        assert audit['checked']==count and len(audit['rejected'])==rejected
        assert audit['legacy_nonconforming_not_reaccepted']==bool(rejected)
        for k, h in audit['sources_sha256'].items():
            assert sha256((ROOT/k).read_bytes()).hexdigest()==h
    for operation in ('response_create', 'agent_history_response_create'):
        definitions = read('../../serve-application-v1.schema.json')['$defs']
        shape = definitions[operation]
        if '$ref' in shape:
            shape = definitions[shape['$ref'].split('/')[-1]]
        assert shape['properties']['q4t_replay_only']['const'] is True
    for filename in ('serve-openapi-v1.json', 'serve-openapi-bundle-v1.json'):
        paths=read('../../'+filename)['paths']
        for path, methods in paths.items():
            if path.startswith('/v1/responses'):
                for method, desc in methods.items():
                    keys = [p for p in desc.get('parameters', []) if p['name']=='Idempotency-Key']
                    assert len(keys)==int(method=='post' and path=='/v1/responses')
    logs = checks['logs']
    assert 'FAILED (failures=4, errors=4)' in logs['schemas-serve_responses-test_contract.py.log']
    assert 'FAILED (failures=1)' in logs['corrected-app.log']
    for filename,n in [('ci',29), ('schema2-serve_responses-test_contract.py',33),
                       ('schema2-serve_chat_storage-test_contract.py',16),
                       ('schemas-serve_protocol-test_history_association.py',22),
                       ('schemas-serve_protocol-test_stored_history.py',13),
                       ('client-serve_responses-test_stream_client.py',190)]:
        text=logs[filename+'.log']
        assert f'Ran {n} tests' in text and text.strip().endswith('OK')
    node=logs['client-serve_responses-test_stream_client.mjs.log']
    assert '# pass 181\n' in node and '# fail 0\n' in node and '# skipped 0\n' in node
    assert logs['tsc.log'].split()==['Version','5.9.3','node-6.34.0','0','node-7.47.0','0']
    assert not logs['schemas----check.log']
    results=read('results.json')
    verify(results)
    for sdk in results:
        for field,bad in [('requests',[['POST','0','/v1/responses']]*2),('outcome','pending')]:
            corrupted=deepcopy(results)
            corrupted[sdk][0][field]=bad
            try:
                verify(corrupted)
            except AssertionError:
                continue
            raise AssertionError('Unexpected SDK evidence accepted')
    print('PASS 8 files, 140 SDK lookups, 371 reader cases, 84 schema/protocol cases, 29 selector cases.')


if __name__=='__main__':
    main()
