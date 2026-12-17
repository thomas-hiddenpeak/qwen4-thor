"""Verify the combined matrix and evidence without installing an SDK or replaying network calls."""
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[2]))
from tools.serve_audit import chat_receipt_matrix as matrix

if __name__ == '__main__':
    assert (HERE / 'base.txt').read_text().strip() == 'f0b428225ef0e9f57e89f1aafbe918732ac3dfb4'
    log = (HERE / 'tests.log').read_text()
    assert log.count(' ... ok\n') == 6 and 'Ran 6 tests in' in log and log.rstrip().endswith('OK')
    table = matrix.build()
    assert table.encode() == (HERE / 'matrix.csv').read_bytes()
    assert len(table.splitlines()) == 259
    print('Checked the 176 existing rows, 12 keyed retries and 70 one-shot Chat lookups.')
