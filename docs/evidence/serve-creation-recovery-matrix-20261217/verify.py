"""Recreate the supplemental matrix without a model, service, SDK or network."""
from collections import Counter
import csv
import io
from pathlib import Path
import sys

here = Path(__file__).resolve().parent
sys.path.insert(0, str(here.parents[2]))
from tools.serve_audit.creation_recovery_matrix import build, require

table = build()
require((here / 'matrix.csv').read_bytes() == table.encode(), 'Stale recovery matrix')
rows = list(csv.DictReader(io.StringIO(table)))
counts = Counter((r['operation'], r['source']) for r in rows)
require(counts == {
    ('automatic_retry', 'thor_tls'): 6,
    ('automatic_retry', 'offline_sdk'): 30,
    ('lookup_sync', 'offline_sdk'): 20,
    ('lookup_sync', 'offline_variant'): 36,
    ('lookup_async', 'offline_sdk'): 30,
    ('lookup_async', 'offline_variant'): 54,
}, 'Source or coverage count changed')
print('Verified 36 automatic retries and 140 lookup-only cases, including six earlier TLS observations')
