"""Check same-fixture sync reads before and after, plus the async control."""
import gzip
from hashlib import sha256
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
PRIOR = HERE.parent/'serve-async-stored-history-20261217'
NORMAL = {
    'restore': ('history', [1, 1, 1]), 'exact': ('history', [1, 1, 1]),
    'cursor': ('page cursors', [1]), 'duplicate': ('duplicate JSON key', [1]),
    'wrong-tool': ('unexpected stored tool result', [1, 1, 1]),
    'busy': ('503', [1]), 'missing': ('404', [1]),
}
PARTIAL = 'complete stored message JSON page'
LIMIT = 'history exceeds byte limit'
OLD = NORMAL | {'single': ('page', [3]), 'across': ('history', [1, 1, 1]), 'partial': (PARTIAL, [3])}
NEW = NORMAL | {'single': (LIMIT, [1]), 'across': (LIMIT, [1, 1]), 'partial': (PARTIAL, [0])}


def verify():
    assert (HERE/'base.txt').read_text().strip() == 'eef15925758ab0c1e4bfc7942b3dd873ed204de1'
    earlier = json.loads((PRIOR/'change-validation.json').read_bytes())
    current = json.loads((HERE/'change-validation.json').read_bytes())
    differences = {k for k, v in earlier['inputs'].items() if current['inputs'].get(k) != v}
    assert differences == {'tools/serve_chat_storage/'+name for name in ('python_client.py','test_contract.py')}
    for name, pin in current['inputs'].items():
        assert sha256((HERE.parents[2]/name).read_bytes()).hexdigest() == pin
    data = json.loads(gzip.decompress((HERE/'checks.json.gz').read_bytes()))
    assert data['exits'] == dict(after=0, tests=0, **{'async': 0})
    assert data['async'] == json.loads((PRIOR/'clients.json').read_bytes())
    for side, expected, count in [('before', OLD, 72), ('after', NEW, 68)]:
        clients = data[side]
        assert clients.keys() == data['async'].keys() == {
            'python-'+v for v in ('2.8.1','2.33.0','3.42.1','3.55.1')}
        total = 0
        for name, result in clients.items():
            assert name == 'python-'+result['version']
            assert result['history_sha256'] == data['async'][name]['history_sha256']
            assert result['cases'].keys() == expected.keys()
            for case, (outcome, chunks) in expected.items():
                row = result['cases'][case]
                assert row['chunks'] == chunks and row['result'] == outcome
                assert row['closed'] == row['gets'] == len(chunks)
                total += len(chunks)
        assert total == count
    assert sum(c['gets'] for row in data['async'].values() for c in row['cases'].values()) == 72
    for key, count in [('test_contract.py', 30), ('test_stored_history.py', 19)]:
        log = data['logs'][key]
        assert f'Ran {count} tests' in log and log.strip().endswith('OK')
    print('Stored Chat: 40 paired sync probes, 48 async controls, 49 contract tests')


if __name__ == '__main__':
    verify()
