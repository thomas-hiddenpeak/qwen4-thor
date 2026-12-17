"""Validate the historical inputs, SDK observations and publication without live transport."""
from collections import Counter
import csv
import hashlib
import io
import json
from pathlib import Path
import sys

here = Path(__file__).resolve().parent
sys.path.insert(0, str(here.parents[2]))
from tools.serve_audit import stored_write_matrix as matrix


def check_recorded_writes():
    base = here.parent/matrix.WRITES
    sys.path.insert(0, str(base))
    from cases import cases
    source = cases()
    saved = matrix.bound_record(here.parent, matrix.WRITES, 'results.json.gz')
    assert saved['wire'] == hashlib.sha256(json.dumps(source, sort_keys=True).encode()).hexdigest()
    cases_by_name = matrix.recovered_writes(matrix.inputs(here.parent)['original'])
    assert len(cases_by_name) == len(source['rows']) == 40
    for row in source['rows']:
        route, outcome, _, status = cases_by_name[row['name']]
        assert (route, outcome, status) == (matrix.route(row['path'].partition('?')[0]),
                                             row['expect'], row['status'])


def verify():
    check_recorded_writes()
    table = matrix.build()
    assert table.encode() == (here/'matrix.csv').read_bytes()
    rows = list(csv.DictReader(io.StringIO(table)))
    assert len(rows) == 938
    assert Counter(r['source'] for r in rows) == dict(
        thor_tls=8, native_tls_fixture=100, offline_sdk=470, offline_variant=360)
    assert Counter(r['retry_counts'] for r in rows[358:]) == {'0': 520, '': 60}
    assert Counter(r['method'] for r in rows[358:]) == {'GET': 50, 'POST': 530}
    versions = matrix.sdk_index(here.parent)
    exits = (here/'replay.log').read_text().splitlines()
    assert sorted(exits) == [v+' 0' for v in versions]
    fresh = [r for r in rows if r['evidence'] == here.name]
    assert Counter(r['sdk'] for r in fresh) == {v: 12 if v.startswith('python-') else 1 for v in versions}
    assert Counter(r['outcome'] for r in fresh) == {'409/'+matrix.STALE: 10, '200/same_history': 40}
    assert all(r['http_attempts'] == '1' and r['retry_counts'] == '0' and
               r['source'] == 'offline_sdk' for r in fresh)
    tests = (here/'tests.log').read_text()
    assert tests.count(' ... ok\n') == 8 and 'Ran 8 tests in' in tests and tests.rstrip().endswith('OK')
    print('PASS 358 published rows, 530 prior SDK observations and 50 new in-memory requests.')


if __name__ == '__main__':
    verify()
