"""Check the offline AsyncOpenAI read and cancellation matrix."""
import gzip
import hashlib
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
EXPECTED = {
    'reverse': (1, 'page'), 'exhausted': (1, 'page'),
    'truncated': (1, 'remaining count'), 'cursor': (1, 'page cursors'),
    'wrong-tool': (3, 'unexpected stored tool result'), 'duplicate': (1, 'duplicate JSON key'),
    'partial': (1, 'complete stored message JSON page'), 'missing': (1, '404'),
    'busy': (1, '503'), 'bytes': (2, 'history exceeds byte limit'),
    'cancel': (2, 'cancelled'), 'restore': (3, 'history'),
}


def verify():
    assert (HERE/'base.txt').read_text().strip() == '60fa7fb9be42095b4bf75a5d29ce39232e94932a'
    clients = json.loads((HERE/'clients.json').read_bytes())
    assert set(clients) == {'python-' + v for v in ('2.8.1', '2.33.0', '3.42.1', '3.55.1')}
    proof = json.loads((HERE/'change-validation.json').read_bytes())
    wire = 'docs/evidence/serve-chat-mixed-history-20261212/http.json.gz'
    assert hashlib.sha256((HERE.parents[2]/wire).read_bytes()).hexdigest() == proof['inputs'][wire]
    requests = 0
    for name, client in clients.items():
        assert name == 'python-' + client['version'] and client['cases'].keys() == EXPECTED.keys()
        assert client['history_sha256'] == '34e76190e11cc2897a2cc55fa2efdd80c1071f5773131a894c8789f5fa081ec2'
        for key, (count, result) in EXPECTED.items():
            assert client['cases'][key] == dict(gets=count, closed=count, result=result)
            requests += count
    assert requests == 72
    tests = json.loads(gzip.decompress((HERE/'units.json.gz').read_bytes()))
    for suite, count in (('test_contract.py', 26), ('test_stored_history.py', 19)):
        log = tests[suite]
        assert log.count(' ... ok\n') == count and f'Ran {count} tests in ' in log
        assert log.rstrip().endswith('OK')
    assert tests['test_contract.py'].count('test_contract.AsyncStoredPages.') == 7
    print('45 tests passed. 4 AsyncOpenAI versions, 48 scenarios, 72 GETs, 72 closed streams.')


if __name__ == '__main__':
    verify()
