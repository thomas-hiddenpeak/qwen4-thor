"""Reconcile the six SDK traces with the native wire messages and unchanged prefix."""
from collections import Counter
import csv
from hashlib import sha256
import gzip
import io
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path[:0] = [str(HERE), str(ROOT)]
from cases import fixtures
from tools.serve_audit import stored_write_matrix as matrix


def compressed(path):
    return json.loads(gzip.decompress(path.read_bytes()))


def check_source():
    files = json.loads((HERE/'files.json').read_bytes())
    old = matrix.bound_record(matrix.EVIDENCE, 'serve-sdk-single-write-20261218', 'files.json')
    markers = {'py':'\n\n_BATCH_ENDPOINTS =', 'mjs':'\nconst batchEndpoints =',
               'd.mts':'\n/** The Batch view'}
    assert files.keys() == old.keys() == {'write_client.'+key for key in markers}
    for ext, marker in markers.items():
        name = 'write_client.'+ext
        source = (ROOT/'tools/serve_responses'/name).read_bytes()
        assert sha256(source).hexdigest() == files[name]
        prefix, sep, _ = source.partition(marker.encode())
        if ext == 'py':
            prefix = prefix.replace(b'import re\n', b'', 1)
        assert sep and sha256(prefix).hexdigest() == old[name]


def check_inputs():
    history = HERE.parent/'serve-batch-business-20261111'
    pages = compressed(HERE/'pages.json.gz')
    for key, body in pages.items():
        assert Path(key).name == key and key.endswith('.wire')
        assert (history/key).read_bytes() == body.encode()
        assert json.loads((history/Path(key).with_suffix('.http.json')).read_bytes())['status'] == 200
    assert Counter(json.loads(raw)['status'] for raw in pages.values()) == {
        'validating':5, 'in_progress':38, 'completed':7, 'cancelling':3, 'cancelled':2}
    samples = fixtures()
    assert samples['key'] == 'job'
    rows = samples['rows']
    assert len(rows) == 115
    assert Counter(row['name'].split('/')[0] for row in rows) == {
        'wire':3, 'history':55, 'control':9, 'invalid':39, 'delivery':9}
    assert {r['reply']['status'] for r in rows if r['expected']=='accept'} == {
        'validating','in_progress','finalizing','completed','failed','expired','cancelling','cancelled'}
    return rows


def check_trace(data, rows):
    versions = matrix.sdk_index(matrix.EVIDENCE)
    assert data.keys() == {'new','old','logs'}
    assert data['old'].keys() == data['new'].keys() == set(versions)
    counts = Counter()
    for sdk in versions:
        node = sdk.startswith('node-')
        modes = {'async_'} if node else {'sync','async_'}
        for group in ('old','new'):
            entry = data[group][sdk]
            assert entry.keys() == modes | {'version'} and entry['version'] == sdk.partition('-')[2]
            for mode in modes:
                for row, observed in zip(rows, entry[mode], strict=True):
                    expected = row['expected']
                    if node and expected in {'301','302','303','307','308'}:
                        expected = 'lost'
                    if group == 'old' and expected == 'reject':
                        expected = 'accept'
                    error = row['reply']['error']['code'] if expected.isdigit() else None
                    assert observed == [row['name'],expected,1,'0',error], (sdk, mode, observed)
                    counts[group,expected] += 1
    assert counts['old','accept'] == 1050 and counts['new','accept'] == 660
    assert counts['new','reject'] == 390 and sum(counts.values()) == 2300
    logs = data['logs']
    assert 'Ran 11 tests in' in logs['unit.py.log'] and logs['unit.py.log'].rstrip().endswith('OK')
    assert all(token in logs['unit.mjs.log'].splitlines() for token in (
        '# tests 10','# pass 10','# fail 0','# skipped 0','# cancelled 0'))
    assert all(logs[sdk+'.types.log'].strip() == 'Version 5.9.3'
               for sdk in versions if sdk.startswith('node-'))


def check_table(clients):
    table = matrix.with_batch_receipts(clients=clients)
    assert table.encode() == (HERE/'matrix.csv').read_bytes()
    rows = list(csv.DictReader(io.StringIO(table)))
    assert len(rows) == 2774 and len({(r['method'],r['path']) for r in rows if r['method']!='GET'}) == 110
    assert Counter(r['outcome'] for r in rows[2744:]) == {
        '200/ok':20, '409/stored_write_outcome_unknown':10}
    log = (HERE/'matrix-tests.log').read_text()
    assert 'Ran 38 tests in' in log and log.rstrip().endswith('OK')


if __name__ == '__main__':
    check_source()
    data = compressed(HERE/'results.json.gz')
    check_trace(data, check_inputs())
    check_table(data['new'])
    print('Verified 1150 paired SDK cases, 30 new sourced lookup rows and 59 unit tests.')
