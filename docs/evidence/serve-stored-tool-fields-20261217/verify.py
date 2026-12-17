"""Compare frozen field paths, Python reader diagnostics, and selected suites."""
from hashlib import sha256
import gzip
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
VALID = {'plain', 'empty-call-list', 'modern', 'legacy', 'empty-tool',
         'parts-tool', 'null-function', 'name-limit'}
INVALID = {
    'user-calls': 'tool_calls', 'system-calls': 'tool_calls',
    'developer-call': 'function_call', 'tool-call': 'function_call',
    'result-id': 'tool_call_id', 'missing-result': 'content',
    'name-absent': 'name', 'name-invalid': 'name', 'name-long': 'name',
    'function-audio': 'audio', 'function-annotations': 'annotations',
    'function-parts': 'content_parts', 'duplicate-id': ['tool_calls', 1, 'id'],
}


def verify():
    trace = json.loads(gzip.decompress((HERE / 'observations.json.gz').read_bytes()))
    proof = json.loads((HERE / 'change-validation.json').read_bytes())
    assert trace['base'] == (HERE / 'base.txt').read_text().strip() == '93dce0d32d538362ff248fd8eaf9bf35e4ff790e'
    assert set(trace['before']) == set(trace['after']) == {
        'python-' + v for v in ('2.8.1', '2.33.0', '3.42.1', '3.55.1')}
    assert trace['changed'].keys() == {'tools/serve_protocol/check_contract.py',
                                        'tools/serve_chat_storage/python_client.py'}
    for path, hashes in trace['changed'].items():
        assert hashes[0] != hashes[1] == proof['inputs'][path]
    wire = 'docs/evidence/serve-chat-mixed-history-20261212/http.json.gz'
    assert sha256((HERE.parents[2] / wire).read_bytes()).hexdigest() == proof['inputs'][wire]
    for sdk, old in trace['before'].items():
        new = trace['after'][sdk]
        assert old['version'] == new['version'] == sdk.split('-')[1]
        assert old['gets'] == new['gets'] == 21
        old, new = old['decisions'], new['decisions']
        assert set(old) == set(new) == VALID.union(INVALID)
        for key in VALID:
            assert old[key] == new[key] == [True, True]
        for key, path in INVALID.items():
            assert old[key][0] is True
            assert new[key][0] == ['data', 0, *(path if isinstance(path, list) else [path])]
            assert type(new[key][1]) is str and new[key][1] and new[key][1] == old[key][1]
    counts = {'stored_history': 17, 'candidate_inputs': 10, 'chat_audio': 9, 'contract': 18,
              'file_inputs': 4, 'generation_schema': 34, 'history_association': 22}
    assert sum(counts.values()) == 114
    for name, count in counts.items():
        log = trace['units']['test_' + name + '.py']
        assert log.count(' ... ok\n') == count and f'Ran {count} tests in ' in log
        assert log.rstrip().endswith('OK')
    print('114 unit tests passed. 32 accepted and 52 rejected SDK pages. Reader decisions unchanged.')


if __name__ == '__main__':
    verify()
