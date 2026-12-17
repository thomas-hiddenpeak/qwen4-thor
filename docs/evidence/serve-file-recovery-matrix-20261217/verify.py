"""Verify recorded SDK and loopback observations offline, without starting a server."""
import csv
import io
import json
from collections import Counter
from pathlib import Path
import sys

here = Path(__file__).resolve().parent
sys.path.insert(0, str(here.parents[2]))
from tools.serve_audit import file_receipt_matrix as matrix

if __name__ == '__main__':
    lease = json.loads((here/'lease.json').read_bytes())
    assert lease['status'] == 'COMPLETED' and lease['child_returncode'] == 0
    assert lease['command'] == ['python3', '-IB', 'docs/evidence/'+here.name+'/driver.py', 'async']
    assert lease['nvml_session']['worker_reaped']
    log = (here/'tests.log').read_text()
    assert log.count(' ... ok\n') == 6 and 'Ran 6 tests in' in log and log.rstrip().endswith('OK')
    table = matrix.build()
    assert table.encode() == (here/'matrix.csv').read_bytes()
    rows = list(csv.DictReader(io.StringIO(table)))
    assert len(rows) == 358
    assert Counter(r['source'] for r in rows) == {
        'thor_tls':8, 'offline_sdk':160, 'offline_variant':90, 'native_tls_fixture':100}
    assert all(r['evidence'] in (matrix.STAGE, here.name) for r in rows[258:])
    for stage, count in ((matrix.STAGE, 78), (here.name, 52)):
        assert sum(int(r['http_attempts']) for r in rows if r['evidence'] == stage) == count
    print('258 earlier rows retained. 100 file recovery scenarios, 78 reused and 52 new SDK requests.')
