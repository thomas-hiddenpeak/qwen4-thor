"""Review stored page cursor decisions without a server or an SDK install."""
import gzip
import hashlib
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
VALID = {'first', 'whole', 'reverse', 'single', 'exhausted'}
INVALID = {
    'wrong-first': ['first_id'], 'wrong-last': ['last_id'],
    'null-first': ['first_id'], 'null-last': ['last_id'],
    'empty-more': ['has_more'], 'empty-first': ['first_id'], 'empty-last': ['last_id'],
    'duplicate': ['data', 1, 'id'], 'interior-repeat': ['data', 3, 'id'],
    'duplicate-desc': ['data', 2, 'id'],
}


def verify():
    trace = json.loads(gzip.decompress((HERE / 'observations.json.gz').read_bytes()))
    proof = json.loads((HERE / 'change-validation.json').read_bytes())
    assert trace['base'] == (HERE / 'base.txt').read_text().strip() == '147ecbb79ee6208e74a25b7da1e5ddcfca2d7266'
    assert set(trace['before']) == set(trace['after']) == {
        'python-' + v for v in ('2.8.1', '2.33.0', '3.42.1', '3.55.1')}
    assert trace['changed'].keys() == {
        'tools/serve_protocol/check_contract.py', 'tools/serve_chat_storage/python_client.py',
        'tools/serve_chat_storage/build_contract.py', 'docs/serve-application-v1.schema.json',
        'docs/serve-openapi-bundle-v1.json'}
    for path, hashes in trace['changed'].items():
        assert hashes[0] != hashes[1] == proof['inputs'][path]
    wire = 'docs/evidence/serve-chat-mixed-history-20261212/http.json.gz'
    assert hashlib.sha256((ROOT / wire).read_bytes()).hexdigest() == proof['inputs'][wire]
    for sdk, old in trace['before'].items():
        new = trace['after'][sdk]
        assert old['version'] == new['version'] == sdk.split('-')[1]
        assert old['gets'] == new['gets'] == 15
        old, new = old['decisions'], new['decisions']
        assert set(old) == set(new) == VALID.union(INVALID)
        for key in VALID:
            assert old[key] == new[key] == [True, True]
        for key, path in INVALID.items():
            message = ('wrong stored Chat completion or message position' if path[0] == 'data'
                       else 'stored message page cursors disagree with its entries')
            assert old[key] == [True, message] and new[key] == [path, message]
    counts = {'stored_history': 19, 'candidate_inputs': 10, 'chat_audio': 9, 'contract': 19,
              'file_inputs': 4, 'generation_schema': 34, 'history_association': 22}
    assert sum(counts.values()) == 117 and trace['schema_check'] == 0
    for name, count in counts.items():
        log = trace['units']['test_' + name + '.py']
        assert log.count(' ... ok\n') == count and f'Ran {count} tests in ' in log
        assert log.rstrip().endswith('OK')
    print('117 tests and schema check passed. 20 valid, 40 invalid, no change to SDK reader results.')


if __name__ == '__main__':
    verify()
